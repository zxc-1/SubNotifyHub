<script setup lang="ts">
// features/config/components/panels/ForwardPanel.vue —— Forward Bridge + MediaHelp
// 旧版蓝本：static/admin_config/src/pages/forward.js render()

import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import PanelHeader from '../PanelHeader.vue'
import { useConfigStore } from '../../store'

const store = useConfigStore()
const toast = useToast()

const FORWARD_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 17 20 12 15 7"/><path d="M4 18v-2a4 4 0 0 1 4-4h12"/></svg>`

function fieldText(id: string): string {
  const value = store.current[id]
  return value == null ? '' : String(value).trim()
}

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
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">Bridge</span>
        </div>
        <div class="form-check-group">
          <FieldCheckbox id="forward_enabled" label="启用 Forward Bridge" />
          <FieldCheckbox id="forward_debug" label="调试模式" />
          <FieldCheckbox id="forward_season_filter" label="启用季度过滤" />
        </div>
        <FieldInput id="forward_sub_cache_ttl" label="订阅缓存 TTL（秒）" type="number" :min="0" />
      </section>
      <details class="svc-section">
        <summary>MediaHelp</summary>
        <FieldInput
          id="forward_mediahelp_base"
          label="MediaHelp 地址"
          type="url"
          placeholder="http://192.168.1.100:8000"
        />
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
      </details>
      <details class="svc-section">
        <summary>鉴权</summary>
        <FieldSecret id="forward_token" label="Bridge Token" placeholder="留空表示不修改" />
        <div class="form-check-group">
          <FieldCheckbox id="forward_allow_no_token" label="允许无 Token 访问" />
          <FieldCheckbox id="forward_allow_public_notify" label="允许公开通知" />
        </div>
      </details>
    </div>
  </article>
</template>
