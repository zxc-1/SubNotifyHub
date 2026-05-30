<script setup lang="ts">
// features/config/components/panels/WebhookPanel.vue —— Webhook 安全
// 旧版蓝本：static/admin_config/src/pages/webhook.js render()

import { useToast } from '@/composables/useToast'
import FieldSecret from '../FieldSecret.vue'
import FieldList from '../FieldList.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import PanelHeader from '../PanelHeader.vue'
import { useConfigStore } from '../../store'

const store = useConfigStore()
const toast = useToast()

const WEBHOOK_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.828 10.172a4 4 0 0 0-5.656 0l-4 4a4 4 0 1 0 5.656 5.656l1.102-1.101"/><path d="M11.172 13.828a4 4 0 0 0 5.656 0l4-4a4 4 0 1 0-5.656-5.656l-1.1 1.1"/></svg>`

async function onTest(): Promise<void> {
  store.setServiceState('webhook', { status: 'loading' })
  const t0 = performance.now()
  try {
    const data = (await store.api.tests.webhook()) as {
      secret_set?: boolean
      allowed_ips_count?: number
      issues?: string[]
    }
    const ms = performance.now() - t0
    const issues = Array.isArray(data?.issues) ? data.issues : []
    const summary = `${data?.secret_set ? 'Secret 已配' : '无 Secret'} · ${data?.allowed_ips_count ?? 0} 个 IP`
    if (issues.length) {
      store.setServiceState('webhook', { status: 'warn', latency_ms: ms, message: issues[0] })
      toast.warn(`Webhook 自检通过但有提醒：${issues.join('；')}`)
    } else {
      store.setServiceState('webhook', { status: 'ok', latency_ms: ms, message: summary })
      toast.success(`Webhook 配置安全 · ${summary}`)
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : '自检失败'
    store.setServiceState('webhook', { status: 'err', message: msg })
    toast.error(`Webhook 自检失败：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel" data-panel="webhook">
    <PanelHeader
      :icon="WEBHOOK_ICON"
      service="webhook"
      title="Webhook 安全"
      subtitle="保护接入链路 · 限制可信来源"
      can-test
      test-text="安全自检"
      @test="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">认证</span>
        </div>
        <FieldSecret
          id="settings_webhook_secret"
          label="Webhook Secret"
          placeholder="用于验证请求签名"
          hint="客户端在 Header 中携带；留空表示不校验"
        />
      </section>
      <details class="svc-section" open>
        <summary>来源限制</summary>
        <FieldList
          id="settings_webhook_allowed_ips"
          label="允许的 IP 地址"
          placeholder="1.2.3.4, 10.0.0.0/8"
          hint="逗号分隔；留空表示不限制"
        />
        <div class="form-check-group">
          <FieldCheckbox
            id="settings_webhook_trust_proxy"
            label="信任代理头（X-Forwarded-For）"
            hint="若部署在反向代理后开启"
          />
        </div>
      </details>
    </div>
  </article>
</template>
