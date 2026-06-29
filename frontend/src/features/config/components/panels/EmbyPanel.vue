<script setup lang="ts">
// features/config/components/panels/EmbyPanel.vue —— Emby Server 配置
// 旧版蓝本：static/admin_config/src/pages/emby.js render()

import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import PanelHeader from '../PanelHeader.vue'
import { useConfigStore } from '../../store'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const toast = useToast()
const { current } = storeToRefs(store)

const EMBY_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 10l4.553-2.276A1 1 0 0 1 21 8.618v6.764a1 1 0 0 1-1.447.894L15 14"/><rect x="3" y="6" width="12" height="12" rx="2"/></svg>`

async function onTest(): Promise<void> {
  const url = String(current.value.settings_emby_base_url ?? '')
    .trim()
    .replace(/\/$/, '')
  const key = String(current.value.settings_emby_api_key ?? '').trim()
  if (!url || !key) {
    toast.warn('请先填写 Emby 地址和 API Key')
    return
  }
  store.setServiceState('emby', { status: 'loading' })
  const t0 = performance.now()
  try {
    const r = await store.api.tests.emby({ url, key: isPhantom(key) ? '' : key })
    const sn = r.server?.server_name ?? ''
    store.setServiceState('emby', {
      status: 'ok',
      latency_ms: performance.now() - t0,
      message: sn,
    })
    toast.success(`Emby 连接成功${sn ? ' · ' + sn : ''}`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '连接失败'
    store.setServiceState('emby', { status: 'err', message: msg })
    toast.error(`Emby 连接失败：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel" data-panel="emby">
    <PanelHeader
      :icon="EMBY_ICON"
      service="emby"
      title="Emby Server"
      subtitle="媒体库元数据 · 通知锚点"
      can-test
      test-text="测试连接"
      @test="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">连接</span>
        </div>
        <div class="svc-grid-2">
          <FieldInput
            id="settings_emby_base_url"
            label="Emby 地址"
            type="url"
            placeholder="http://192.168.1.100:8096"
            hint="包含端口号；不要带末尾斜杠"
          />
          <FieldSecret
            id="settings_emby_api_key"
            label="API Key"
            placeholder="从 Emby Dashboard 生成"
          />
        </div>
      </section>
      <details class="svc-section">
        <summary>行为</summary>
        <div class="svc-grid-2">
          <div class="form-group">
            <label class="form-label">封面图片等待</label>
            <FieldCheckbox id="settings_emby_wait_image" label="通知前等待 Emby 抓取封面" />
          </div>
          <FieldInput
            id="settings_emby_wait_image_max"
            label="最大等待时间（秒）"
            type="number"
            :min="1"
            :max="60"
            hint="超时即放弃等待，直接发出通知"
          />
        </div>
      </details>
    </div>
  </article>
</template>
