<script setup lang="ts">
// features/config/components/panels/WebhookPanel.vue —— Emby 回调鉴权
// 这 4 项只保护 POST /emby/webhook（core/webhook_security.py verify_emby_webhook）：
// 先比对来源 IP（可选），再比对查询参数 ?token=（可选）。不是签名，也不读请求头。
// /notify/mediahelp、/cd2/task、TG Bot webhook 各用各的密钥，不受这里影响。
// 概览链路按一次回调的校验顺序显示，风险按表单当前值实时计算；
// 侧栏状态点按已保存的配置计算（store.buildWebhookDerivedState）。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldTags from '../FieldTags.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import CfgCopy from '../CfgCopy.vue'
import CfgHero from '../CfgHero.vue'
import CfgFlow, { type FlowNode } from '../CfgFlow.vue'
import { useConfigStore } from '../../store'
import { ICON } from '../../icons'
import { isPhantom } from '../../utils'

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

const allowedCount = computed(() => listCount(current.value.settings_webhook_allowed_ips))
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

// 既没有 Secret 也没有 IP 白名单：任何能访问本服务的来源都可以调用。
const wideOpen = computed(() => !secretOn.value && allowedCount.value === 0)
const proxyIneffective = computed(() => trustProxy.value && trustedCount.value === 0)
const risky = computed(() => wideOpen.value || proxyIneffective.value)

const nodes = computed<FlowNode[]>(() => [
  {
    key: 'emby',
    label: 'EMBY 回调',
    brand: 'emby',
    text: true,
    value: 'POST /emby/webhook',
    lines: [{ text: '新条目入库时 Emby 推过来' }, { text: '只有这一个入口受这里保护' }],
  },
  {
    key: 'ip',
    label: '来源 IP',
    icon: ICON.globe,
    value: allowedCount.value ? String(allowedCount.value) : '不限',
    unit: allowedCount.value ? '条规则' : '',
    tone: allowedCount.value ? 'ok' : undefined,
    lines: [
      trustProxy.value
        ? proxyIneffective.value
          ? { text: '信任代理头，但可信代理为空：不起作用', tone: 'warn' }
          : { text: `可信代理 ${trustedCount.value} 个：按 X-Forwarded-For 比对`, tone: 'accent' }
        : { text: '按直连地址比对，不读代理头' },
    ],
  },
  {
    key: 'token',
    label: 'TOKEN 校验',
    icon: ICON.shield,
    focus: !wideOpen.value,
    text: true,
    value: secretOn.value ? '?token= 校验开' : '不校验',
    tone: secretOn.value ? 'ok' : wideOpen.value ? 'warn' : undefined,
    lines: secretOn.value
      ? [{ text: '不对就拒绝，不是签名', tone: 'accent' }]
      : wideOpen.value
        ? [{ text: '没有 Secret 也没有 IP 白名单', tone: 'warn' }]
        : [{ text: '只靠来源 IP 限制' }],
  },
])
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="webhook">
    <CfgHero
      :icon="WEBHOOK_ICON"
      title="Webhook 安全"
      subtitle="Emby 回调鉴权"
      :tone="risky ? 'warn' : 'ok'"
      :label="risky ? '有风险' : '已防护'"
    />
    <div class="svc-panel-body">
      <section class="svc-section cfg-overview">
        <CfgFlow :nodes="nodes" label="一次 Emby 回调经过的校验" />
        <CfgNote v-if="wideOpen" tone="warn">
          既没有 Secret 也没有 IP 白名单：任何能访问本服务的来源都可以调用这个接口。
        </CfgNote>
      </section>

      <CfgSection title="Token 校验" meta="保存后立即生效">
        <CfgCopy
          label="填到 Emby 里的回调地址"
          desc="按当前浏览器访问的地址拼成；Emby 访问本服务用的地址不同时请替换。"
          code-id="webhook-callback"
          :value="callback.show"
          :copy-value="callback.copy"
          :badge="callback.badge"
          :badge-tone="callback.tone"
        />
        <FieldSecret
          id="settings_webhook_secret"
          label="Webhook Secret"
          placeholder="留空表示不校验"
          wide
          hint="Emby 里的回调地址要带 ?token=<Secret>；服务端只比对这个查询参数，不是签名，也不读请求头。"
        />
        <CfgNote tone="warn">Secret 放在 URL 里，会出现在 Emby、反向代理和访问日志中。</CfgNote>
      </CfgSection>

      <CfgSection title="来源 IP">
        <FieldTags
          id="settings_webhook_allowed_ips"
          label="允许的来源 IP"
          kind="ip"
          wide
          unit="条"
          empty-readout="不限"
          placeholder="192.168.1.10 或 10.0.0.0/8，回车添加"
          :invalid-hint="IP_INVALID_HINT"
          empty-text="留空表示不限制来源。支持 IPv4、IPv6 和 CIDR。"
          hint="比对的是直接连上来的地址。部署在反向代理或 Docker 网关后面时，看到的是代理的地址，要配合下面的反向代理设置。"
        />
      </CfgSection>

      <CfgSection
        title="反向代理"
        :meta="trustProxy ? `信任 ${trustedCount} 个代理` : '不信任代理头'"
      >
        <FieldSwitch
          id="settings_webhook_trust_proxy"
          label="信任代理头"
          desc="直连地址属于可信代理时，改用 X-Forwarded-For 最左边的地址（没有时用 X-Real-IP）。单独打开没有效果。"
        />
        <FieldTags
          id="settings_webhook_trusted_proxy_ips"
          label="可信代理 IP"
          kind="ip"
          unit="个"
          empty-readout="无"
          placeholder="172.17.0.1，回车添加"
          :invalid-hint="IP_INVALID_HINT"
          hint="反向代理或 Docker 网关的地址，支持 CIDR。"
        />
        <CfgNote v-if="proxyIneffective" tone="warn">
          可信代理为空：后端会忽略代理头，按直连地址比对。
        </CfgNote>
      </CfgSection>
    </div>
  </article>
</template>
