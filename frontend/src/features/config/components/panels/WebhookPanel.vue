<script setup lang="ts">
// features/config/components/panels/WebhookPanel.vue —— Emby 回调鉴权
// 这 4 项只保护 POST /emby/webhook（core/webhook_security.py verify_emby_webhook）：
// 先比对来源 IP（可选），再比对 Secret（可选）：X-Webhook-Token 请求头、Authorization: Bearer、
// 查询参数 ?token=，任一处对上即可。不是签名。Emby 自己只能把 Secret 放进地址，请求头要靠反向代理加。
// /notify/mediahelp、/cd2/task、TG Bot webhook 各用各的密钥，不受这里影响。
// 主体是一张「防护等级」卡：两道关（来源 IP、Token）各开没开、合起来是什么等级；
// 下面按校验顺序并排两道关的设置。风险按表单当前值实时计算；侧栏状态点按已保存的配置计算。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldTags from '../FieldTags.vue'
import CfgNote from '../CfgNote.vue'
import CfgCopy from '../CfgCopy.vue'
import CfgHero from '../CfgHero.vue'
import { useConfigStore } from '../../store'
import { ICON } from '../../icons'
import { isPhantom } from '../../utils'
import { isIpOrCidr } from '../../validators'

const store = useConfigStore()
const { current, original } = storeToRefs(store)

const WEBHOOK_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.828 10.172a4 4 0 0 0-5.656 0l-4 4a4 4 0 1 0 5.656 5.656l1.102-1.101"/><path d="M11.172 13.828a4 4 0 0 0 5.656 0l4-4a4 4 0 1 0-5.656-5.656l-1.1 1.1"/></svg>`

const IP_INVALID_HINT = '有一项格式不对，整次保存都会被拒绝'

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

function listCount(v: unknown): number {
  return Array.isArray(v) ? v.filter((x) => String(x ?? '').trim()).length : 0
}

const secretNow = computed(() => String(current.value.settings_webhook_secret ?? ''))
const secretSaved = computed(() => String(original.value.settings_webhook_secret ?? ''))
const secretOn = computed(() => secretNow.value.trim().length > 0)
// 本次新输入的明文才能拼进可复制的地址；已保存的只有脱敏串。
const secretTyped = computed(
  () => secretOn.value && secretNow.value !== secretSaved.value && !isPhantom(secretNow.value),
)

// 防护等级只算格式对的：有一条格式不对整次保存都会被拒，它不会生效
const allowedIps = computed(() =>
  Array.isArray(current.value.settings_webhook_allowed_ips)
    ? (current.value.settings_webhook_allowed_ips as unknown[])
        .map((x) => String(x ?? '').trim())
        .filter(Boolean)
    : [],
)
const allowedCount = computed(() => allowedIps.value.filter((ip) => isIpOrCidr(ip)).length)
const allowedInvalid = computed(() => allowedIps.value.length - allowedCount.value)
const trustProxy = computed(() => truthy(current.value.settings_webhook_trust_proxy))
const trustedCount = computed(() => listCount(current.value.settings_webhook_trusted_proxy_ips))

const base = `${window.location.origin}/emby/webhook`
const callback = computed(() => {
  if (!secretOn.value) return { show: base, copy: base, badge: '不带 token', tone: 'warn' as const }
  if (secretTyped.value) {
    const full = `${base}?token=${encodeURIComponent(secretNow.value)}`
    return {
      show: `${base}?token=••••••`,
      copy: full,
      badge: '复制即含新 Secret',
      tone: 'ok' as const,
    }
  }
  const placeholder = `${base}?token=<你的 Secret>`
  return {
    show: placeholder,
    copy: placeholder,
    badge: '需替换为你的 Secret',
    tone: 'idle' as const,
  }
})

// 后端看到私网来源带了代理头、却没被采信：多半是反向代理没配可信。表单里改好之后就不再给按钮。
const proxyHint = computed(() => store.webhookProxyHint)
const trustedIps = computed(() =>
  Array.isArray(current.value.settings_webhook_trusted_proxy_ips)
    ? (current.value.settings_webhook_trusted_proxy_ips as unknown[]).map(String)
    : [],
)
const proxyHintWhy = computed(() =>
  proxyHint.value?.reason === 'trust_disabled' ? '但没打开上面的开关' : '但它不在可信代理 IP 里',
)
const proxyHintFixed = computed(() => {
  const hint = proxyHint.value
  return !!hint && trustProxy.value && trustedIps.value.includes(hint.peer)
})
const proxyHintSeen = computed(() =>
  String(proxyHint.value?.seen_at ?? '')
    .slice(0, 16)
    .replace('T', ' '),
)

function trustProxyPeer(): void {
  const hint = proxyHint.value
  if (!hint) return
  store.setField('settings_webhook_trust_proxy', true)
  if (!trustedIps.value.includes(hint.peer)) {
    store.setField('settings_webhook_trusted_proxy_ips', [...trustedIps.value, hint.peer])
  }
}

// /metrics 只认 Authorization: Bearer <METRICS_TOKEN>；没配时接口关闭（403）
const metricsOn = computed(
  () => String(current.value.settings_metrics_token ?? '').trim().length > 0,
)

// 既没有 Secret 也没有 IP 白名单：任何能访问本服务的来源都可以调用。
const wideOpen = computed(() => !secretOn.value && allowedCount.value === 0)
const proxyIneffective = computed(() => trustProxy.value && trustedCount.value === 0)
const risky = computed(() => wideOpen.value || proxyIneffective.value)

const ipOn = computed(() => allowedCount.value > 0)
const ipGateText = computed(() => {
  const bad = allowedInvalid.value
  if (!ipOn.value) return bad ? `不限（${bad} 条格式不对）` : '不限'
  return bad ? `${allowedCount.value} 条（另有 ${bad} 条格式不对）` : `${allowedCount.value} 条`
})
const level = computed(() => {
  if (ipOn.value && secretOn.value) {
    return {
      n: 3,
      tone: 'ok',
      title: '两道关都开着',
      text: '只接受来源 IP 在白名单里、并且带对 Secret 的请求。',
    }
  }
  if (secretOn.value) {
    return {
      n: 2,
      tone: 'ok',
      title: '只校验 Token',
      text: '带对 Secret 才放行；再加 IP 白名单可以挡住拿到地址的外部请求。',
    }
  }
  if (ipOn.value) {
    return {
      n: 2,
      tone: 'warn',
      title: '只限制来源 IP',
      text: '白名单里的地址不用任何凭证就能调用；建议再加一个 Secret。',
    }
  }
  return {
    n: 1,
    tone: 'err',
    title: '完全开放',
    text: '任何能访问本服务的来源都可以调用这个接口，伪造入库通知。',
  }
})
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="webhook">
    <CfgHero
      :icon="WEBHOOK_ICON"
      title="Webhook 安全"
      subtitle="Emby 回调鉴权 · /metrics"
      :tone="risky ? 'warn' : 'ok'"
      :label="risky ? '有风险' : '已防护'"
    />
    <div class="svc-panel-body">
      <section class="svc-section wh-body">
        <div class="cfg-card wh-shield" :data-tone="level.tone">
          <div class="wh-shield-main">
            <span class="wh-shield-icon" aria-hidden="true">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="1.6"
                stroke-linejoin="round"
              >
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                <polyline v-if="level.n === 3" points="8.5 12 11 14.5 15.5 9.5" stroke-width="2" />
                <line v-else-if="level.n === 1" x1="12" y1="8" x2="12" y2="13" stroke-width="2" />
              </svg>
            </span>
            <div class="wh-shield-text">
              <span class="cfg-eyebrow">POST /emby/webhook 的防护</span>
              <strong>{{ level.title }}</strong>
              <p>{{ level.text }}</p>
              <div class="wh-gates">
                <span class="wh-gate" :data-on="ipOn">
                  <span v-html="ipOn ? ICON.lock : ICON.unlock" />
                  第一道 · 来源 IP {{ ipGateText }}
                </span>
                <span class="wh-gate" :data-on="secretOn">
                  <span v-html="secretOn ? ICON.lock : ICON.unlock" />
                  第二道 · Token {{ secretOn ? '校验' : '不校验' }}
                </span>
              </div>
            </div>
            <div class="wh-meter" :aria-label="`防护等级 ${level.n} / 3`">
              <i v-for="k in 3" :key="k" :class="{ on: k <= level.n }" />
              <small>{{ ['开放', '一道', '两道'][level.n - 1] }}</small>
            </div>
          </div>
          <div class="wh-shield-foot">
            <CfgCopy
              label="填到 Emby 里的回调地址"
              desc="按当前浏览器访问的地址拼成；Emby 访问本服务用的地址不同时请替换。保存后立即生效，每次请求都重新读配置。"
              code-id="webhook-callback"
              :value="callback.show"
              :copy-value="callback.copy"
              :badge="callback.badge"
              :badge-tone="callback.tone"
            />
            <p class="wh-scope">
              只保护 Emby 回调。<code>/notify/mediahelp</code>、<code>/cd2/task</code>、TG Bot
              回调各用各的密钥，不受这里影响。
            </p>
          </div>
        </div>

        <div class="wh-layers">
          <div class="cfg-card wh-layer" :data-on="ipOn">
            <header>
              <span class="wh-layer-no">1</span>
              <div>
                <h3>来源 IP</h3>
                <p>先比对连上来的地址</p>
              </div>
              <span class="wh-layer-lock" v-html="ipOn ? ICON.lock : ICON.unlock" />
            </header>
            <FieldTags
              id="settings_webhook_allowed_ips"
              label="允许的来源 IP"
              kind="ip"
              unit="条"
              empty-readout="不限"
              placeholder="192.168.1.10 或 10.0.0.0/8，回车添加"
              rejects="any"
              :invalid-hint="IP_INVALID_HINT"
              empty-text="留空表示不限制来源。支持 IPv4、IPv6 和 CIDR。"
              hint="支持 IPv4、IPv6 和 CIDR。"
            />
            <div class="wh-proxy">
              <FieldSwitch
                id="settings_webhook_trust_proxy"
                plain
                label="部署在反向代理后面"
                desc="直连地址属于下面的可信代理时，从 X-Forwarded-For 最右边往左跳过可信代理，取第一个地址（没有这个头时用 X-Real-IP）。"
              />
              <FieldTags
                v-if="trustProxy"
                id="settings_webhook_trusted_proxy_ips"
                label="可信代理 IP"
                kind="ip"
                unit="个"
                placeholder="172.17.0.1，回车添加"
                rejects="any"
                :invalid-hint="IP_INVALID_HINT"
                hint="反向代理或 Docker 网关的地址，支持 CIDR。"
              />
              <CfgNote v-if="proxyIneffective" tone="warn">
                可信代理为空：后端会忽略代理头，按直连地址比对，这个开关目前不起作用。
              </CfgNote>
              <div v-if="proxyHint" class="wh-proxy-hint" data-role="proxy-hint" role="status">
                <p>
                  <b>可能在反向代理后面</b>：{{ proxyHintSeen }} 收到来自
                  <code>{{ proxyHint.peer }}</code> 的请求，带着 <code>{{ proxyHint.header }}</code
                  >，{{ proxyHintWhy }}。
                </p>
                <p class="wh-proxy-hint-why">
                  这是按「私网地址带了代理头」推测的。如果它真是你的反向代理，经它转进来的请求都会按
                  <code>{{ proxyHint.peer }}</code>
                  算来源 IP：IP 白名单、登录限流都按它算，一个人连续输错密码，其他人也会被一起限流。
                </p>
                <p v-if="proxyHintFixed" class="wh-proxy-hint-done">已在表单里填好，保存后生效。</p>
                <button
                  v-else
                  class="wh-proxy-hint-fix"
                  type="button"
                  data-action="trust-proxy-peer"
                  @click="trustProxyPeer"
                >
                  确认是我的反向代理：把 {{ proxyHint.peer }} 设为可信
                </button>
              </div>
            </div>
            <p class="wh-layer-foot">
              不在名单里：返回 <code>403 IP_NOT_ALLOWED</code>，不再比对 Token。
            </p>
          </div>

          <div class="cfg-card wh-layer" :data-on="secretOn">
            <header>
              <span class="wh-layer-no">2</span>
              <div>
                <h3>Token</h3>
                <p>再比对地址或请求头里的 Secret</p>
              </div>
              <span class="wh-layer-lock" v-html="secretOn ? ICON.lock : ICON.unlock" />
            </header>
            <FieldSecret
              id="settings_webhook_secret"
              label="Webhook Secret"
              placeholder="留空表示不校验"
              hint="填了之后，Emby 里的回调地址要带 ?token=<Secret>；前面有反向代理时，也可以让代理加 X-Webhook-Token 或 Authorization: Bearer 请求头。不是签名。"
            />
            <div class="wh-anatomy" :data-on="secretOn" aria-hidden="true">
              <span class="wh-anatomy-url">
                <span>/emby/webhook</span><b>?token=</b><i>{{ secretOn ? '••••••' : '不校验' }}</i>
              </span>
              <small>地址里带 Secret 时，比对的是高亮的这一段</small>
            </div>
            <CfgNote tone="warn"
              >放在 URL 里的 Secret 会出现在 Emby、反向代理和访问日志中；改由反向代理加
              X-Webhook-Token 请求头，地址里就不用带。</CfgNote
            >
            <p class="wh-layer-foot">
              缺少：<code>403 MISSING_TOKEN</code>；不对：<code>403 INVALID_TOKEN</code>。
            </p>
          </div>
        </div>

        <div class="cfg-card wh-layer wh-metrics" data-card="metrics" :data-on="metricsOn">
          <header>
            <span class="wh-layer-no wh-metrics-icon" aria-hidden="true">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="2"
                stroke-linecap="round"
                stroke-linejoin="round"
              >
                <path d="M3 3v18h18" />
                <path d="M7 15l4-4 3 3 5-6" />
              </svg>
            </span>
            <div>
              <h3>监控指标 /metrics</h3>
              <p>给 Prometheus 采集用，和 Emby 回调无关</p>
            </div>
            <span class="wh-layer-lock" v-html="metricsOn ? ICON.lock : ICON.unlock" />
          </header>
          <div class="wh-metrics-body">
            <FieldSecret
              id="settings_metrics_token"
              label="METRICS_TOKEN"
              placeholder="留空表示关闭 /metrics"
              hint="采集端在请求头带 Authorization: Bearer <Token>（Prometheus 的 authorization.credentials 填同一个值）。保存后立即生效，不用重启。"
            />
            <p v-if="metricsOn" class="wh-layer-foot">
              已开启：只认 <code>Authorization: Bearer</code>，缺少或不对返回 <code>401</code>。
            </p>
            <p v-else class="wh-layer-foot">
              没填：<code>/metrics</code> 关闭，一律返回 <code>403</code>；填了之后只认
              <code>Authorization: Bearer</code>。
            </p>
          </div>
        </div>
      </section>
    </div>
  </article>
</template>

<style scoped>
.wh-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-top: 20px;
}
/* 防护等级卡：盾牌 + 结论 + 两道关 + 三格等级；底部一栏是要填到 Emby 里的回调地址 */
.wh-shield {
  --tone: var(--state-error);
  --brand: var(--tone);
}
.wh-shield-main {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 24px;
  padding: 24px 26px;
}
.wh-shield-foot {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px 26px 18px;
  border-top: 1px solid var(--border);
  border-radius: 0 0 15px 15px;
  background: color-mix(in srgb, var(--text) 2%, transparent);
}
.wh-shield[data-tone='ok'] {
  --tone: var(--state-success);
}
.wh-shield[data-tone='warn'] {
  --tone: var(--state-warning);
}
.wh-shield-icon {
  display: inline-grid;
  place-items: center;
  width: 84px;
  height: 84px;
  border-radius: 24px;
  color: var(--tone);
  background: color-mix(in srgb, var(--tone) 12%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--tone) 30%, transparent);
}
.wh-shield-icon svg {
  width: 44px;
  height: 44px;
}
.wh-shield-text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.wh-shield-text strong {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--text-strong);
}
.wh-shield-text p {
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--muted);
}
.wh-gates {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}
.wh-gate {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  font-weight: 500;
  color: var(--text-faint);
  border: 1px dashed var(--border-strong);
}
.wh-gate :deep(svg) {
  width: 13px;
  height: 13px;
}
.wh-gate[data-on='true'] {
  color: var(--state-success);
  border-style: solid;
  border-color: color-mix(in srgb, var(--state-success) 40%, transparent);
  background: color-mix(in srgb, var(--state-success) 9%, transparent);
}
.wh-meter {
  display: grid;
  grid-template-columns: repeat(3, 14px);
  grid-template-rows: 56px auto;
  align-items: end;
  column-gap: 5px;
  row-gap: 8px;
  justify-items: center;
}
.wh-meter i {
  width: 14px;
  border-radius: 5px;
  background: color-mix(in srgb, var(--text) 10%, transparent);
}
.wh-meter i:nth-child(1) {
  height: 22px;
}
.wh-meter i:nth-child(2) {
  height: 38px;
}
.wh-meter i:nth-child(3) {
  height: 56px;
}
.wh-meter i.on {
  background: var(--tone);
  box-shadow: 0 0 12px -2px color-mix(in srgb, var(--tone) 70%, transparent);
}
.wh-meter small {
  grid-column: 1 / -1;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--tone);
  white-space: nowrap;
}

/* 两道关并排：按校验顺序 */
.wh-layers {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.wh-layer {
  --brand: var(--state-idle);
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 20px;
}
.wh-layer[data-on='true'] {
  --brand: var(--state-success);
}
.wh-layer header {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
}
.wh-layer-no {
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  font-size: var(--fs-sm);
  font-weight: 700;
  color: var(--text);
  box-shadow: inset 0 0 0 2px var(--border-strong);
}
.wh-layer[data-on='true'] .wh-layer-no {
  color: var(--state-success);
  box-shadow: inset 0 0 0 2px color-mix(in srgb, var(--state-success) 60%, transparent);
}
.wh-layer h3 {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.wh-layer header p {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.wh-layer-lock {
  display: inline-grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 10px;
  color: var(--text-faint);
  background: color-mix(in srgb, var(--text) 6%, transparent);
}
.wh-layer[data-on='true'] .wh-layer-lock {
  color: var(--state-success);
  background: color-mix(in srgb, var(--state-success) 12%, transparent);
}
.wh-layer-lock :deep(svg) {
  width: 15px;
  height: 15px;
}
.wh-proxy {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 14px 16px;
  border-radius: 12px;
  background: color-mix(in srgb, var(--text) 4%, transparent);
}
/* 后端观察到的「反向代理没配可信」：琥珀色，带一键设为可信 */
.wh-proxy-hint {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid color-mix(in srgb, var(--state-warning) 40%, var(--border));
  border-radius: 12px;
  background: color-mix(in srgb, var(--state-warning) 9%, var(--surface-1));
  font-size: var(--fs-sm);
  line-height: 1.65;
  color: var(--muted);
}
.wh-proxy-hint b {
  color: color-mix(in srgb, var(--state-warning) 70%, var(--text-strong));
}
.wh-proxy-hint code {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: 0.92em;
  color: var(--text-strong);
}
.wh-proxy-hint-why {
  font-size: var(--fs-xs);
}
.wh-proxy-hint-done {
  color: var(--state-success);
  font-weight: 600;
}
.wh-proxy-hint-fix {
  align-self: flex-start;
  padding: 6px 12px;
  border: 1px solid color-mix(in srgb, var(--state-warning) 55%, var(--border));
  border-radius: 999px;
  background: var(--bg);
  color: var(--text-strong);
  font: inherit;
  font-size: var(--fs-xs);
  font-weight: 600;
  cursor: pointer;
}
.wh-proxy-hint-fix:hover {
  border-color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 10%, var(--bg));
}
.wh-proxy-hint-fix:focus-visible {
  outline: 2px solid var(--state-warning);
  outline-offset: 2px;
}
/* /metrics：和两道关并列的第三张卡，占满一行；左边 Token，右边说明 */
.wh-metrics-icon svg {
  width: 15px;
  height: 15px;
}
.wh-metrics-body {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr);
  gap: 16px 24px;
  align-items: end;
}
@media (max-width: 860px) {
  .wh-metrics-body {
    grid-template-columns: 1fr;
  }
}
/* 第二道关比对的是哪一段：地址里 ?token= 之后高亮 */
.wh-anatomy {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: -4px;
}
.wh-anatomy-url {
  display: flex;
  align-items: center;
  min-width: 0;
  height: 34px;
  padding: 0 12px;
  border-radius: 10px;
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-sm);
  color: var(--text-faint);
  background: var(--surface-1);
  border: 1px dashed var(--border-strong);
  white-space: nowrap;
  overflow: hidden;
}
.wh-anatomy-url b,
.wh-anatomy-url i {
  font-style: normal;
  font-weight: 600;
  color: var(--text);
}
.wh-anatomy-url i {
  margin-left: 2px;
  padding: 2px 6px;
  border-radius: 6px;
  color: var(--text-faint);
  background: color-mix(in srgb, var(--text) 8%, transparent);
}
.wh-anatomy[data-on='true'] .wh-anatomy-url i {
  color: var(--state-success);
  background: color-mix(in srgb, var(--state-success) 14%, transparent);
}
.wh-anatomy small {
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
/* 两张卡的底边对齐：被拒时返回什么 */
.wh-layer-foot {
  margin-top: auto;
  padding-top: 12px;
  border-top: 1px solid var(--border);
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
}
.wh-scope {
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
}
.wh-scope code,
.wh-layer-foot code {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: 0.92em;
  padding: 0 4px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--text) 9%, transparent);
  color: var(--text);
}

@media (max-width: 860px) {
  .wh-layers {
    grid-template-columns: minmax(0, 1fr);
  }
  .wh-shield-main {
    grid-template-columns: auto minmax(0, 1fr);
  }
  .wh-meter {
    display: none;
  }
}
@media (max-width: 560px) {
  .wh-shield-main {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
    padding: 18px;
  }
  .wh-shield-foot {
    padding: 14px 18px 16px;
  }
  .wh-shield-icon {
    width: 60px;
    height: 60px;
    border-radius: 18px;
  }
  .wh-shield-icon svg {
    width: 32px;
    height: 32px;
  }
}
</style>
