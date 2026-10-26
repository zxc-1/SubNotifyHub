<script setup lang="ts">
// features/config/components/panels/TmdbPanel.vue —— TMDB
// 所有调用都用 v3 的 api_key 查询参数（integrations/tmdb_gateway.py）；后端没有测试接口，
// 所以概览卡只说「已填写 / 未填写」，不显示假的连通状态。
// 匹配策略 4 项由后端投影到 /config/get，这里登记后可编辑；召回来源是逗号分隔的 str。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldInput from '../FieldInput.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import PanelHeader from '../PanelHeader.vue'
import ProbeCard from '../ProbeCard.vue'
import { useConfigStore } from '../../store'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const { current, original } = storeToRefs(store)

const TMDB_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18"/><path d="M9 9v12"/></svg>`

const PROVIDER_OPTIONS = [
  { value: 'imdb_suggest,douban_suggest', label: 'IMDb → 豆瓣', hint: '默认' },
  { value: 'douban_suggest,imdb_suggest', label: '豆瓣 → IMDb' },
  { value: 'imdb_suggest', label: '只用 IMDb' },
  { value: 'douban_suggest', label: '只用豆瓣' },
]

const DEPENDENTS = [
  {
    name: 'Emby 通知',
    effect: '照常发出，只是拿不到 TMDB 的元数据和横图候选，改用 Emby、NFO 或本地文件。',
  },
  { name: 'TG 识别 115 分享链接', effect: '无法自动匹配，Bot 会提示附带 tmdb:ID 或用 /bind。' },
  { name: 'TG /search', effect: '只回复「未找到匹配的 TMDB 条目」，看不出是缺 Key。' },
  { name: '豆瓣热榜自动订阅', effect: '订阅需要 tmdb_id，缺 Key 时匹配失败。' },
  {
    name: '海报与标题',
    effect: 'Rapid 任务、首页发现、去重分组的海报和 Forward 目录标题显示为空或占位。',
  },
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
const providersEmpty = computed(
  () => String(current.value.settings_tmdb_external_id_recall_providers ?? '').trim() === '',
)
const strategyMeta = computed(
  () => `提前停止${earlyStopOn.value ? '开' : '关'} · 兜底召回${recallOn.value ? '开' : '关'}`,
)
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="tmdb">
    <PanelHeader
      :icon="TMDB_ICON"
      service="tmdb"
      title="TMDB"
      subtitle="元数据 · 分享识别 · 热榜"
      :show-status-pill="false"
    />
    <div class="svc-panel-body">
      <div class="cfg-overview">
        <ProbeCard
          :tone="keyFilled ? 'idle' : 'warn'"
          :label="keyFilled ? 'API Key 已填写 · 未验证' : '未填写 API Key'"
        >
          <p class="tmdb-deps-title">这些功能依赖这个 Key，缺 Key 时：</p>
          <dl class="tmdb-deps">
            <div v-for="d in DEPENDENTS" :key="d.name" class="tmdb-dep">
              <dt>{{ d.name }}</dt>
              <dd>{{ d.effect }}</dd>
            </div>
          </dl>
          <template #note>后端没有 TMDB 测试接口，所以这里不显示连通状态。</template>
        </ProbeCard>
      </div>

      <CfgSection title="凭证" :collapsible="false">
        <FieldSecret
          id="settings_tmdb_api_key"
          label="TMDB API Key"
          placeholder="v3 API Key"
          hint="只能用 v3 API Key；v4 读取令牌不能用，填了会被 TMDB 拒绝，相关功能静默拿不到结果。"
        />
        <CfgNote v-if="looksLikeV4Token" tone="warn">
          这个值以 <code>eyJ</code> 开头，像是 v4 读取令牌，不是 v3 API Key。请改填 v3 API Key。
        </CfgNote>
        <CfgNote>
          保存后立即生效，但有几处会滞后：别名补全在缺 Key 时停用 30 分钟；Rapid 的未匹配结果缓存 1
          小时；热榜里已失败的条目按退避间隔重试（默认起步 2 到 6 小时）。
        </CfgNote>
      </CfgSection>

      <CfgSection title="匹配策略" :meta="strategyMeta">
        <FieldSwitch
          id="settings_tmdb_safe_early_stop"
          :fallback="true"
          label="安全提前停止"
          desc="已有明显胜出的候选时提前结束搜索，少发请求；关闭后总是走完整个搜索流程，更慢但更全。"
        />
        <FieldSwitch
          id="settings_tmdb_enable_external_id_recall"
          :fallback="true"
          label="外部 ID 兜底召回"
          desc="标题搜索和别名补全之后候选仍不可靠时，按标题和年份去 IMDb／豆瓣查 IMDb ID，再用 TMDB /find 反查。命中只作为高分候选参与评分，不直接锁定；类型不一致的命中会被丢弃。"
        />
        <FieldChoice
          id="settings_tmdb_external_id_recall_providers"
          label="召回来源（按顺序尝试）"
          :options="PROVIDER_OPTIONS"
          unknown-hint="自定义顺序"
          :disabled="!recallOn"
        />
        <CfgNote v-if="recallOn && providersEmpty" tone="warn">
          召回来源为空：兜底召回开着，但一个来源都不会尝试。
        </CfgNote>
        <FieldInput
          id="settings_tmdb_external_id_recall_timeout_sec"
          label="召回超时"
          type="number"
          suffix="秒"
          :min="0.1"
          :max="60"
          step="0.5"
          strict
          :disabled="!recallOn"
          hint="每次外部查询的超时，范围 0.1–60 秒。"
        />
      </CfgSection>
    </div>
  </article>
</template>

<style scoped>
.tmdb-deps-title {
  font-size: var(--fs-sm);
  color: var(--muted);
}
.tmdb-deps {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tmdb-dep {
  display: grid;
  grid-template-columns: 148px minmax(0, 1fr);
  gap: 12px;
  font-size: var(--fs-sm);
  line-height: 1.55;
}
.tmdb-dep dt {
  font-weight: 600;
  color: var(--text-strong);
}
.tmdb-dep dd {
  color: var(--muted);
}
@media (max-width: 560px) {
  .tmdb-dep {
    grid-template-columns: 1fr;
    gap: 2px;
  }
}
</style>
