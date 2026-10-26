<script setup lang="ts">
// features/config/components/panels/TmdbPanel.vue —— TMDB
// 所有调用都用 v3 的 api_key 查询参数（integrations/tmdb_gateway.py）；后端没有测试接口，
// 所以顶部只说「已填写 / 未填写」，不显示假的连通状态。
// 匹配策略 4 项由后端投影到 /config/get，这里登记后可编辑；召回来源是逗号分隔的 str。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldTune from '../FieldTune.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import CfgHero from '../CfgHero.vue'
import CfgFlow, { type FlowNode } from '../CfgFlow.vue'
import { useConfigStore } from '../../store'
import { ICON } from '../../icons'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const { current, original } = storeToRefs(store)

const TMDB_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18"/><path d="M9 9v12"/></svg>`

const PROVIDER_OPTIONS = [
  {
    value: 'imdb_suggest,douban_suggest',
    label: 'IMDb → 豆瓣',
    desc: '先查 IMDb，查不到再查豆瓣（默认）。',
  },
  {
    value: 'douban_suggest,imdb_suggest',
    label: '豆瓣 → IMDb',
    desc: '先查豆瓣，查不到再查 IMDb。',
  },
  { value: 'imdb_suggest', label: '只用 IMDb', desc: '只查 IMDb。' },
  { value: 'douban_suggest', label: '只用豆瓣', desc: '只查豆瓣。' },
]

const TIMEOUT_PRESETS = [
  { value: 3, label: '3 秒' },
  { value: 6, label: '6 秒' },
  { value: 10, label: '10 秒' },
]

// 依赖这个 Key 的地方，以及缺 Key 时的表现（逐项核对过调用方）
const USES = [
  { name: 'Emby 通知', missing: 'Emby 通知照发，但没有 TMDB 元数据和横图' },
  { name: 'TG 识别 115 分享', missing: 'TG 识别 115 分享链接会匹配失败' },
  { name: 'TG /search', missing: '/search 只回复「未找到」' },
  { name: '豆瓣热榜订阅', missing: '豆瓣热榜订阅匹配失败' },
  { name: '海报与标题', missing: 'Rapid、首页发现、去重分组没有海报' },
]

function truthy(v: unknown, fallback: boolean): boolean {
  if (v == null || v === '') return fallback
  return v === true || v === 'true' || v === 1 || v === '1'
}

const keyText = computed(() => String(current.value.settings_tmdb_api_key ?? '').trim())
const keyFilled = computed(() => keyText.value.length > 0)
// 只检查本次新输入的值：已保存的值前端拿到的是脱敏串。
const looksLikeV4Token = computed(() => {
  const saved = String(original.value.settings_tmdb_api_key ?? '')
  return keyText.value !== saved && !isPhantom(keyText.value) && keyText.value.startsWith('eyJ')
})

const recallOn = computed(() => truthy(current.value.settings_tmdb_enable_external_id_recall, true))
const earlyStopOn = computed(() => truthy(current.value.settings_tmdb_safe_early_stop, true))
const providersText = computed(() =>
  String(current.value.settings_tmdb_external_id_recall_providers ?? '').trim(),
)
const providersEmpty = computed(() => providersText.value === '')
const providerLabel = computed(
  () => PROVIDER_OPTIONS.find((o) => o.value === providersText.value)?.label ?? '自定义顺序',
)

const nodes = computed<FlowNode[]>(() => [
  {
    key: 'key',
    label: 'API KEY',
    icon: ICON.key,
    text: true,
    value: keyFilled.value ? '已填写' : '未填写',
    tone: keyFilled.value ? 'idle' : 'warn',
    lines: keyFilled.value
      ? [{ text: 'v3 API Key' }, { text: '后端没有测试接口，无法在线验证' }]
      : [{ text: '在 TMDB 账号设置 → API 申请 v3 Key', tone: 'warn' }],
  },
  {
    key: 'match',
    label: '匹配策略',
    icon: ICON.search,
    focus: true,
    text: true,
    value: recallOn.value ? `兜底召回 · ${providerLabel.value}` : '只用标题搜索',
    lines: [
      {
        text: earlyStopOn.value ? '有明显胜出的候选时提前停止' : '总是走完整个搜索流程',
        tone: 'accent',
      },
      { text: recallOn.value ? '候选不可靠时按外部 ID 反查' : '不按外部 ID 反查' },
    ],
  },
  {
    key: 'use',
    label: '用到 TMDB 的地方',
    icon: ICON.film,
    value: String(USES.length),
    unit: '处',
    tone: keyFilled.value ? undefined : 'warn',
    lines: keyFilled.value
      ? [{ text: USES.map((u) => u.name).join(' · ') }]
      : USES.slice(0, 3).map((u) => ({ text: u.missing, tone: 'warn' as const })),
  },
])
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="tmdb">
    <CfgHero
      :icon="TMDB_ICON"
      title="TMDB"
      subtitle="元数据 · 分享识别 · 热榜"
      :tone="keyFilled ? 'idle' : 'warn'"
      :label="keyFilled ? '已填写 · 无法在线验证' : '未填写 API Key'"
    />
    <div class="svc-panel-body">
      <section class="svc-section cfg-overview">
        <CfgFlow :nodes="nodes" label="TMDB 的配置和用途" />
      </section>

      <CfgSection
        title="凭证"
        meta="保存后立即生效"
        footnote="有几处会滞后：别名补全在缺 Key 时停用 30 分钟；Rapid 的未匹配结果缓存 1 小时；热榜里已失败的条目按退避间隔重试（起步 2 到 6 小时）。"
      >
        <FieldSecret
          id="settings_tmdb_api_key"
          label="API Key"
          placeholder="v3 API Key"
          wide
          hint="只能用 v3 API Key。v4 读取令牌会被 TMDB 拒绝，相关功能静默拿不到结果。"
        />
        <CfgNote v-if="looksLikeV4Token" tone="warn">
          这个值以 <code>eyJ</code> 开头，像是 v4 读取令牌，不是 v3 API Key。
        </CfgNote>
      </CfgSection>

      <CfgSection title="匹配策略" meta="影响识别准确率和请求量">
        <FieldSwitch
          id="settings_tmdb_safe_early_stop"
          :fallback="true"
          label="安全提前停止"
          desc="已有明显胜出的候选时提前结束搜索，少发请求；关闭后总是走完整个流程，更慢但更全。"
        />
        <FieldSwitch
          id="settings_tmdb_enable_external_id_recall"
          :fallback="true"
          label="外部 ID 兜底召回"
          desc="候选仍不可靠时，按标题和年份去 IMDb / 豆瓣查 IMDb ID，再用 TMDB /find 反查。命中只作为高分候选，不直接锁定。"
        />
        <FieldChoice
          id="settings_tmdb_external_id_recall_providers"
          label="召回来源"
          :options="PROVIDER_OPTIONS"
          unknown-hint="自定义顺序"
          :disabled="!recallOn"
        />
        <FieldTune
          id="settings_tmdb_external_id_recall_timeout_sec"
          label="召回超时"
          unit="秒"
          :min="0.1"
          :max="60"
          :step="0.1"
          strict
          :presets="TIMEOUT_PRESETS"
          :disabled="!recallOn"
          disabled-readout="已关闭"
          hint="每次外部查询的超时，0.1–60 秒。"
        />
        <CfgNote v-if="recallOn && providersEmpty" tone="warn">
          召回来源为空：兜底召回开着，但一个来源都不会尝试。
        </CfgNote>
      </CfgSection>
    </div>
  </article>
</template>
