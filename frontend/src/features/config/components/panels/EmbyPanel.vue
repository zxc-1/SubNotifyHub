<script setup lang="ts">
// features/config/components/panels/EmbyPanel.vue —— Emby Server
// 通知由 Emby 推送到 POST /emby/webhook 触发，用推送自带的条目数据，不依赖这里的地址和 Key；
// 地址和 Key 只用于本服务主动访问 Emby：拼海报/背景图地址、缺横图时回查、首页统计和「最近入库」、媒体去重扫描。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import CfgGroup from '../CfgGroup.vue'
import CfgHero, { type HeroFact } from '../CfgHero.vue'
import { useConfigStore } from '../../store'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const toast = useToast()
const { current, services } = storeToRefs(store)

const EMBY_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 10l4.553-2.276A1 1 0 0 1 21 8.618v6.764a1 1 0 0 1-1.447.894L15 14"/><rect x="3" y="6" width="12" height="12" rx="2"/></svg>`

// EMBY_WAIT_FOR_IMAGE_ENABLED 后端默认 True：字段缺失时按开启显示。
function truthy(v: unknown): boolean {
  if (v == null || v === '') return true
  return v === true || v === 'true' || v === 1 || v === '1'
}

const waitEnabled = computed(() => truthy(current.value.settings_emby_wait_image))
const waitSeconds = computed(() => {
  const n = Number(current.value.settings_emby_wait_image_max)
  return Number.isFinite(n) ? n : 15
})
const waitMeta = computed(() => {
  if (!waitEnabled.value || waitSeconds.value <= 0) return '不等待'
  return `最多等 ${waitSeconds.value} 秒`
})
const workerCount = computed(() => {
  const n = Number(current.value.notifier_notifier_concurrency)
  return Number.isFinite(n) && n > 0 ? n : 3
})

const facts = computed<HeroFact[]>(() => {
  const f = services.value.emby?.facts
  if (!f) return []
  const out: HeroFact[] = []
  if (f.server_name) out.push({ label: '服务器', value: String(f.server_name) })
  if (f.version) out.push({ label: '版本', value: String(f.version), mono: true })
  return out
})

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
      facts: { server_name: sn, version: r.server?.version ?? '' },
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
  <article class="svc-panel cfg-panel" data-panel="emby">
    <CfgHero
      :icon="EMBY_ICON"
      title="Emby Server"
      subtitle="媒体库 · 封面 · 首页"
      service="emby"
      background="emby"
      :facts="facts"
      action-text="测试连接"
      action-title="用表单里的地址和 Key 请求 /Users 和 /System/Info/Public：证明本服务连得上 Emby、Key 有效，不证明你的浏览器能打开这个地址"
      :action-busy="services.emby?.status === 'loading'"
      @action="onTest"
    />
    <div class="svc-panel-body">
      <CfgGroup
        title="连接"
        desc="通知由 Emby 推送触发，不填这里也能收到。地址和 Key 用于本服务主动访问 Emby：拼海报和背景图、首页统计和「最近入库」、媒体去重扫描。"
      >
        <FieldInput
          id="settings_emby_base_url"
          label="Emby 地址"
          type="url"
          placeholder="http://192.168.1.100:8096"
          hint="首页「最近入库」的跳转链接也用它拼成，所以你的浏览器也要能打开。"
        />
        <FieldSecret
          id="settings_emby_api_key"
          label="API Key"
          placeholder="在 Emby 管理后台生成"
        />
      </CfgGroup>

      <CfgGroup title="横图等待" :meta="waitMeta">
        <FieldSwitch
          id="settings_emby_wait_image"
          :fallback="true"
          label="等待 Emby 生成横图"
          desc="本地 fanart、Emby 背景图和 TMDB 背景图都没有时，每 3 秒查一次 Emby；超时就改用海报发出通知。"
        />
        <FieldInput
          id="settings_emby_wait_image_max"
          label="最长等待"
          type="number"
          suffix="秒"
          integer
          strict
          :disabled="!waitEnabled"
          :hint="`0 表示不等待。等待期间占用一个通知协程（共 ${workerCount} 个），设得太长会拖慢其他通知。`"
        />
      </CfgGroup>
    </div>
  </article>
</template>
