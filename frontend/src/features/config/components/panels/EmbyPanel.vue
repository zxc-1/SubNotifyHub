<script setup lang="ts">
// features/config/components/panels/EmbyPanel.vue —— Emby Server
// 通知由 Emby 推送到 POST /emby/webhook 触发，用推送自带的条目数据，不依赖这里的地址和 Key；
// 地址和 Key 只用于本服务主动访问 Emby：拼海报/背景图地址、缺横图时回查、首页统计和「最近入库」、媒体去重扫描。
// 概览链路按一条通知的真实顺序：Emby 推送 → 等横图（回查 Emby）→ 进通知器发出。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldTune from '../FieldTune.vue'
import CfgSection from '../CfgSection.vue'
import CfgHero from '../CfgHero.vue'
import CfgFlow, { type FlowNode } from '../CfgFlow.vue'
import { useConfigStore } from '../../store'
import { useBackgroundCheck, useProbe } from '../../probe'
import { ICON } from '../../icons'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const toast = useToast()
const { current, services } = storeToRefs(store)
const probe = useProbe('emby')
const background = useBackgroundCheck('emby')

const EMBY_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 10l4.553-2.276A1 1 0 0 1 21 8.618v6.764a1 1 0 0 1-1.447.894L15 14"/><rect x="3" y="6" width="12" height="12" rx="2"/></svg>`

const WAIT_PRESETS = [
  { value: 0, label: '不等待' },
  { value: 15, label: '15 秒' },
  { value: 30, label: '30 秒' },
  { value: 60, label: '60 秒' },
]

// 字段缺失时按后端默认值显示（EMBY_WAIT_FOR_IMAGE_ENABLED 默认 True）。
function truthy(v: unknown, fallback: boolean): boolean {
  if (v == null || v === '') return fallback
  return v === true || v === 'true' || v === 1 || v === '1'
}

const waitEnabled = computed(() => truthy(current.value.settings_emby_wait_image, true))
const waitSeconds = computed(() => {
  const n = Number(current.value.settings_emby_wait_image_max)
  return Number.isFinite(n) ? n : 15
})
const workerCount = computed(() => {
  const n = Number(current.value.notifier_notifier_concurrency)
  return Number.isFinite(n) && n > 0 ? n : 3
})
const channelText = computed(() => {
  const v = current.value.notifier_notifier_types
  const list = (Array.isArray(v) ? v : String(v ?? '').split(','))
    .map((x) => String(x ?? '').trim())
    .filter(Boolean)
  if (!list.length) return 'Telegram'
  return list.map((t) => (t === 'telegram' ? 'Telegram' : t === 'dummy' ? '演练' : t)).join(' + ')
})
const dryRun = computed(() => truthy(current.value.notifier_notifier_dry_run, false))

const host = computed(() => {
  const raw = String(current.value.settings_emby_base_url ?? '').trim()
  return raw.replace(/^[a-z]+:\/\//i, '').replace(/\/.*$/, '')
})

const nodes = computed<FlowNode[]>(() => {
  const p = probe.value
  const f = services.value.emby?.facts
  const name = String(f?.server_name ?? '')
  const version = String(f?.version ?? '')
  const server: FlowNode = {
    key: 'server',
    label: 'EMBY 服务器',
    brand: 'emby',
    text: true,
    value:
      p.status === 'ok'
        ? name || '已连接'
        : p.status === 'err'
          ? '连接失败'
          : p.status === 'loading'
            ? '检测中…'
            : host.value || '未填写地址',
    tone: p.status === 'ok' ? 'ok' : p.status === 'err' ? 'err' : host.value ? 'idle' : 'warn',
    lines: [],
  }
  if (p.status === 'ok') {
    server.lines!.push({
      text: [version && `版本 ${version}`, p.latency != null && `${p.latency}ms`, p.when]
        .filter(Boolean)
        .join(' · '),
      tone: 'ok',
    })
  } else if (p.message) {
    server.lines!.push({ text: p.message, tone: 'err' })
  } else {
    server.lines!.push({
      text: p.edited ? '配置已修改，点右上角重新测试' : '未测试：点右上角「测试连接」',
    })
  }
  server.lines!.push({ text: background.value.text, tone: background.value.tone })

  const wait: FlowNode = {
    key: 'wait',
    label: '等待横图',
    icon: ICON.image,
    focus: true,
    value: !waitEnabled.value || waitSeconds.value <= 0 ? '不等' : String(waitSeconds.value),
    unit: !waitEnabled.value || waitSeconds.value <= 0 ? '' : '秒',
    lines: [
      { text: '本地 fanart、Emby 和 TMDB 背景图都没有时才等', tone: 'accent' },
      { text: '每 3 秒问一次 Emby，超时改用海报' },
    ],
  }
  const notify: FlowNode = {
    key: 'notify',
    label: '发出通知',
    icon: ICON.send,
    text: true,
    value: dryRun.value ? '演练（不发送）' : channelText.value,
    tone: dryRun.value ? 'warn' : undefined,
    lines: [{ text: '先经过通知器的去重和剧集聚合' }],
    cta: '通知器设置',
  }
  return [server, wait, notify]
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
      action-text="测试连接"
      action-title="用表单里的地址和 Key 请求 /Users 和 /System/Info/Public：证明本服务连得上 Emby、Key 有效，不证明你的浏览器能打开这个地址"
      :action-busy="services.emby?.status === 'loading'"
      @action="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section cfg-overview">
        <CfgFlow
          :nodes="nodes"
          label="一条入库通知的处理顺序"
          @cta="store.setActiveService('notifier')"
        />
      </section>

      <CfgSection
        title="连接"
        meta="不填也能收到通知"
        desc="地址和 Key 用于本服务主动访问 Emby：拼海报和背景图、缺横图时回查、首页统计和「最近入库」、媒体去重扫描。"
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
          hint="在 Emby 管理后台生成；填好后点右上角「测试连接」。"
        />
      </CfgSection>

      <CfgSection title="横图等待" meta="保存后立即生效">
        <FieldSwitch
          id="settings_emby_wait_image"
          :fallback="true"
          label="等待 Emby 生成横图"
          desc="入库时还没有横图，就先等一会儿再发通知；关闭后直接用海报。只等横图，不会让 Emby 去抓取。"
        />
        <FieldTune
          id="settings_emby_wait_image_max"
          label="最长等待"
          unit="秒"
          integer
          :presets="WAIT_PRESETS"
          :format="(n) => (n <= 0 ? '不等待' : `${n} 秒`)"
          :disabled="!waitEnabled"
          disabled-readout="已关闭"
          :hint="`等待期间占用一个通知协程（共 ${workerCount} 个），设得太长会拖慢其他通知。`"
        />
      </CfgSection>
    </div>
  </article>
</template>
